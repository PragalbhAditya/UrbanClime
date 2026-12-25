import { QueryClientProvider } from "@tanstack/react-query"
import { useState } from "react"
import { Route, Routes } from "react-router"
import { Toaster } from "@/components/ui/sonner"
import { Home, NotFound, RequireSession, SignedOutOnly } from "@/features/auth/guards"
import { AcceptInvitation, ForgotPassword, Register, ResetPassword, SignIn, VerifyEmail } from "@/features/auth/pages"
import { CustomerPage, PlatformLayout, PlatformPage } from "@/features/billing/platform"
import { SubscriptionPage } from "@/features/billing/subscription-page"
import { CityPage } from "@/features/city/city-page"
import { ComparePage } from "@/features/comparison/compare-page"
import { Dashboard } from "@/features/dashboard/dashboard"
import { MapPage } from "@/features/gis/map-page"
import { InterventionsPage } from "@/features/interventions/interventions-page"
import { StationsPage } from "@/features/monitoring/stations-page"
import { StudioPage } from "@/features/studio/studio-page"
import { NewOrganization } from "@/features/organizations/new-organization"
import { People } from "@/features/organizations/people"
import { Profile } from "@/features/profile/profile"
import { NewProject } from "@/features/projects/new-project"
import { ProjectList } from "@/features/projects/project-list"
import { ProjectPage } from "@/features/projects/project-page"
import { ReportsPage } from "@/features/reports/reports-page"
import { OrganizationLayout } from "@/layouts/organization-layout"
import { makeQueryClient } from "@/services/queries"

export function App() {
  const [client] = useState(makeQueryClient)
  return (
    <QueryClientProvider client={client}>
      <Routes>
        <Route element={<SignedOutOnly />}>
          <Route path="sign-in" element={<SignIn />} />
          <Route path="register" element={<Register />} />
        </Route>
        <Route path="forgot-password" element={<ForgotPassword />} />
        <Route path="reset-password" element={<ResetPassword />} />
        <Route element={<RequireSession />}>
          <Route index element={<Home />} />
          <Route path="verify-email" element={<VerifyEmail />} />
          <Route path="accept-invitation" element={<AcceptInvitation />} />
          <Route path="new-organization" element={<NewOrganization />} />
          <Route path="o/:organizationId/projects/:projectId/map" element={<MapPage />} />
          <Route path="o/:organizationId/projects/:projectId/designs/:designId" element={<StudioPage />} />
          <Route path="platform" element={<PlatformLayout />}>
            <Route index element={<PlatformPage />} />
            <Route path="organizations/:organizationId" element={<CustomerPage />} />
          </Route>
          <Route path="o/:organizationId" element={<OrganizationLayout />}>
            <Route index element={<Dashboard />} />
            <Route path="projects" element={<ProjectList />} />
            <Route path="projects/new" element={<NewProject />} />
            <Route path="projects/:projectId" element={<ProjectPage />} />
            <Route path="projects/:projectId/stations" element={<StationsPage />} />
            <Route path="projects/:projectId/interventions" element={<InterventionsPage />} />
            <Route path="projects/:projectId/compare" element={<ComparePage />} />
            <Route path="projects/:projectId/city" element={<CityPage />} />
            <Route path="projects/:projectId/reports" element={<ReportsPage />} />
            <Route path="people" element={<People />} />
            <Route path="subscription" element={<SubscriptionPage />} />
            <Route path="profile" element={<Profile />} />
          </Route>
        </Route>
        <Route path="*" element={<NotFound />} />
      </Routes>
      <Toaster />
    </QueryClientProvider>
  )
}
